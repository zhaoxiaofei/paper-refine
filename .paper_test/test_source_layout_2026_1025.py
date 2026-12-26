#!/usr/bin/env python3
"""Structural invariants of the simplified tree (2026-10-25).

Run:  python3 .paper_test/test_source_layout_2026_1025.py

* every maintained source file is <= 10,000 lines;
* the two loaders are thin and their ordered parts directories exist;
* the input-area names and the removed compatibility aliases stay removed;
* the shared CSV writer is the ONLY `csv.DictWriter` site;
* `--champion-select` and its persisted `set-champion-select` command exist.
"""
from __future__ import annotations

import ast
import importlib.util
import os
import re
import sys
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
FAILS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def maintained_sources() -> list:
    """Every maintained .py file (the tree's own code, not fixtures/scratch).

    os.walk with pruning, not rglob: the repo carries multi-GB scratch trees
    (paper_rounds, debug_runs, test logs) and walking them just to discard them
    made this structural check take minutes.
    """
    skip = {".git", "__pycache__", "tmp", "debug_runs", "paper_rounds", "audit_data",
            ".pytest_cache", ".ruff_cache", "node_modules", ".paper_test", "media",
            "uploads", "revision_history", "pylibs", "vendor", "_vendor"}
    out = []
    for root, dirs, files in os.walk(WS):
        dirs[:] = sorted(d for d in dirs if d not in skip)
        for name in files:
            if name.endswith(".py"):
                out.append(Path(root) / name)
    return sorted(out)


def test_line_limit():
    print("\n== every source file is <= 10,000 lines ==")
    offenders = []
    for p in maintained_sources():
        n = len(p.read_text(encoding="utf-8", errors="replace").splitlines())
        if n > 10000:
            offenders.append(f"{p.relative_to(WS)}: {n}")
    check("no maintained source file exceeds 10,000 lines", not offenders, str(offenders))
    for name in ("paper_refine_pipeline.py", "paper_docx_format.py"):
        n = len((WS / name).read_text(encoding="utf-8").splitlines())
        check(f"{name} is a thin loader (<= 1,000 lines)", n <= 1000, f"{n} lines")


def test_loaders_and_parts():
    print("\n== loaders execute ordered parts; the parts directories exist ==")
    for stem, parts_name in (("paper_refine_pipeline", "paper_pipeline_parts"),
                             ("paper_docx_format", "paper_docx_format_parts")):
        parts = WS / parts_name
        files = sorted(parts.glob("p[0-9][0-9]_*.py"))
        check(f"{parts_name}/ exists with ordered parts", parts.is_dir() and bool(files),
              str(files[:2]))
        check(f"{parts_name}/ has no part over 10,000 lines",
              all(len(p.read_text(encoding="utf-8").splitlines()) <= 10000 for p in files))
        # Every part compiles as a real file on its own (no syntax fragments).
        bad = []
        for p in files:
            try:
                ast.parse(p.read_text(encoding="utf-8"))
            except SyntaxError as e:
                bad.append(f"{p.name}: {e}")
        check(f"{stem}_parts/ files are real Python sources", not bad, str(bad))
    pp = load("layout_pipeline", WS / "paper_refine_pipeline.py")
    fmt = load("layout_format", WS / "paper_docx_format.py")
    check("the loaded pipeline exposes its public helpers",
          all(hasattr(pp, n) for n in ("champion_select_of", "auto_champion_vid",
                                       "write_csv_atomic", "module_manifest", "main")))
    check("the loaded formatter exposes its public helpers",
          all(hasattr(fmt, n) for n in ("analyse_package", "tier_of", "write_json", "main")))
    manifest = pp.module_manifest(WS)
    check("the module manifest records both parts directories",
          manifest.get("paper_pipeline_parts") and manifest.get("paper_docx_format_parts"),
          str({k: (str(v)[:8] if v else None) for k, v in manifest.items()}))


def test_removed_compatibility():
    print("\n== the removed compatibility spellings stay removed ==")
    pp = load("layout_pipeline_compat", WS / "paper_refine_pipeline.py")
    fmt = load("layout_format_compat", WS / "paper_docx_format.py")
    check("no legacy input-area constants", not any(
        hasattr(pp, n) for n in ("PRISTINE_DIR_LEGACY", "RAW_DATA_DIR_LEGACY",
                                 "JOURNAL_MODE_NONE", "JOURNAL_MODE_ALIASES")))
    check("no legacy-name resolver", not any(
        hasattr(pp, n) for n in ("existing_dirname", "canonicalize_raw_data_dir")))
    check("input-area names are canonical",
          pp.PRISTINE_DIRNAMES == ("non-revised",)
          and pp.RAW_DATA_DIRNAMES == ("raw-data",)
          and pp.RAW_DATA_DIR == "raw-data")
    check("the pre-rename spelling is setup-only, not a read fallback",
          pp.RAW_DATA_SOURCE_LEGACY_DIR == "raw_data"
          and "raw_data" not in pp.RAW_DATA_DIRNAMES
          and "raw_data" not in pp.EVIDENCE_DIRNAMES)
    check("the formatter's evidence areas agree",
          fmt.RAW_DATA_DIRNAMES == ("raw-data",)
          and "raw_figs" not in fmt.EVIDENCE_DIRNAMES)
    check("the legacy author-to-complete values are gone",
          "on" not in pp.AUTHOR_TO_COMPLETE_MODES
          and "document" in pp.AUTHOR_TO_COMPLETE_MODES)
    check("the legacy revision-mode alias is gone", "none" not in pp.JOURNAL_MODES)
    check("the shared CSV writer is defined", hasattr(pp, "write_csv_atomic"))
    # No second writer implementation outside the helper.
    sites = []
    for p in maintained_sources():
        if p.name == "p04_utils.py" and p.parent.name == "paper_pipeline_parts":
            continue
        if "csv.DictWriter" in p.read_text(encoding="utf-8", errors="replace"):
            sites.append(str(p.relative_to(WS)))
    check("csv.DictWriter exists only in the shared helper", not sites, str(sites))


def test_champion_select_cli():
    print("\n== the champion-selection surface exists ==")
    pp = load("layout_pipeline_cs", WS / "paper_refine_pipeline.py")
    parser = pp.build_parser()
    # Parse a representative invocation without touching a root.
    ns = parser.parse_args(["run", "--root", "/tmp/x", "--champion-select", "integrate"])
    check("run accepts --champion-select integrate", ns.champion_select == "integrate")
    ns = parser.parse_args(["setup", "--source", "/tmp/x", "--root", "/tmp/y"])
    check("the flag defaults to None (the config/default decides)",
          ns.champion_select is None)
    ns = parser.parse_args(["set-champion-select", "revise", "--root", "/tmp/x"])
    check("set-champion-select persists revise", ns.mode == "revise")
    # F39 (2026-12-03) removed the per-invocation flag from `decide`: a
    # completed round keeps the mode recorded in its plan, so the flag could
    # not change anything. `set-champion-select` is the supported surface.
    try:
        parser.parse_args(["decide", "--root", "/tmp/x", "--champion-select", "judge"])
        rejected = False
    except SystemExit:
        rejected = True
    check("decide rejects the removed per-invocation --champion-select", rejected)


def test_fact_preservation_prompts():
    print("\n== every role is told that a fact is not a removal surface ==")
    pp = load("layout_pipeline_facts", WS / "paper_refine_pipeline.py")
    check("the shared decision block carries rule D8",
          "A FACT IS NOT A REMOVAL SURFACE" in pp.SHARED_DECISION_BLOCK)
    revise_flat = " ".join(pp.REVISE_DIRECTIVES.split())
    check("the revise directives name the fact-preserving repair",
          "FACT-PRESERVING REPAIR" in revise_flat
          and "never by removing the sentence" in revise_flat)
    check("the audit may drop an invented requirement and a delete-the-fact remedy",
          "invents a requirement the corpus's recorded rules do not" in pp.AUDIT_DIRECTIVES
          and "no confirmed finding may be resolved by deleting the fact" in pp.AUDIT_DIRECTIVES)
    check("the review discovery prompt forbids invented structural findings",
          "Discovery findings obey shared rule D8" in pp.REVIEW_DIRECTIVES)
    check("the probe prompt is open-ended, not fenced by a structural requirement",
          "You do NOT need a recorded rule, a structural requirement or a prior class" in pp.COLD_START_DIRECTIVES
          and "OPEN-ENDED OVERRIDE" in pp.COLD_START_DIRECTIVES)


def test_operational_contract():
    print("\n== runner default, AGENTS binding and the frozen-root rule ==")
    run_all = load("layout_run_all", WS / ".paper_test" / "run_all.py")
    check("run_all.py defaults to 32 jobs", getattr(run_all, "DEFAULT_JOBS", None) == 32,
          str(getattr(run_all, "DEFAULT_JOBS", None)))
    readme = (WS / "README.md").read_text(encoding="utf-8")
    flat_readme = " ".join(readme.split())
    check("README documents the 32-job default",
          "32 jobs by default" in flat_readme, flat_readme[:200])
    check("README says AGENTS.md is binding and a violation is a bug",
          "is binding" in flat_readme and "must be respected" in flat_readme
          and "violation of any such rule is a" in flat_readme
          and "bug" in flat_readme)
    guide = (WS / "AGENTS.md").read_text(encoding="utf-8")
    check("AGENTS.md says a rule violation is a bug",
          "violation of any rule is a bug" in " ".join(guide.split()))
    budget = 32_768
    size = len(guide.encode("utf-8"))
    check(f"AGENTS.md fits the default Codex project instruction budget ({size} <= {budget} bytes)",
          size <= budget)
    policy_paths = re.findall(r"\]\((docs/agent-policy/[^)\s]+\.md)\)", guide)
    check("AGENTS.md links the policy files in precedence order",
          policy_paths == [
              "docs/agent-policy/roles-and-audits.md",
              "docs/agent-policy/evidence-and-selection.md",
              "docs/agent-policy/coverage-and-delivery.md",
              "docs/agent-policy/runtime-and-profiles.md",
              "docs/agent-policy/diagnostics-and-recovery.md",
              "docs/agent-policy/read-only-boundaries.md",
          ])
    agents = "\n".join((WS / path).read_text(encoding="utf-8") for path in policy_paths)
    flat_agents = " ".join(agents.split())
    check("every rule appears once, with diagnostics before Rule 14",
          re.findall(r"^## (Rule \d+[A-C]?\.|Diagnostic severity, recovery and `--fail-tier`)$",
                     agents, re.MULTILINE)
          == [*(f"Rule {key}." for key in ("1", "1A", "1B", "1C")),
              *(f"Rule {key}." for key in range(2, 14)),
              "Diagnostic severity, recovery and `--fail-tier`", "Rule 14."])
    check("AGENTS.md requires setup to freeze every runtime file into --root",
          "A root runs a frozen copy" in flat_agents
          and "must copy every maintained-checkout runtime asset the running project "
              "executes or reads by path" in flat_agents)
    # Layout-independent: the rules are `## Rule N.` headings with the principle as
    # their opening sentence (AGENTS.md is reformatted for reading, not reworded).
    check("AGENTS.md separates finding generation from finding-consuming repair",
          "## Rule 1A." in agents and "Detection and repair are separate." in agents
          and "## Rule 1B." in agents
          and "Every finding-consuming session independently re-verifies" in agents
          and "finding-generating" in agents and "finding-consuming" in agents)
    check("AGENTS.md names the integrator's donor set as a caller-supplied candidate source",
          "caller-supplied candidate source" in agents
          and "generates no new finding" in agents
          and "invents no third reading" in agents)
    check("AGENTS.md limits the language/format exception to the role's own candidate",
          "in-role mechanical language/format pass" in agents
          and "may not change a claim, fact" in agents)
    check("AGENTS.md scopes the source-hierarchy agreement rule to the session's mandate",
          "where a session's mandate reaches the change" in flat_agents
          and "not an independent obligation to edit a conflict outside a session's "
              "admitted scope" in flat_agents)
    check("AGENTS.md makes the mechanical language pass an express exception",
          "express exception to Rule 1A's opening restriction on editing outside assigned items" in flat_agents)
    check("AGENTS.md treats a gap record as coverage, not as a finding",
          "A gap record (`unable — <gap>`, rule 1's guided-review-off case) is a "
          "coverage row, not a finding" in flat_agents)
    check("AGENTS.md defines own/peer by the version whose defect the row names",
          "A comparison's `introduced` row names the TARGET version's defect" in flat_agents
          and "its `resolved` row names the OPPONENT version's defect" in flat_agents
          and "never against the other side" in flat_agents
          and "`own` is such a row filed where that version was the comparison's target"
              in flat_agents
          and "`peer` is such a row filed where that version was the comparison's opponent"
              in flat_agents
          and "the judge never sees another session's findings" in flat_agents)
    check("AGENTS.md scopes the candidate digest to the judged corpus",
          "The candidate digest covers the judged corpus" in flat_agents
          and "The assembled journal submission is a derived, narrower view" in flat_agents)
    check("AGENTS.md does not claim corpus is always written",
          "written whenever a publishable champion corpus exists" in flat_agents
          and "When there is no publishable champion corpus" in flat_agents)
    check("AGENTS.md normalizes rule 12's two transformations before comparing lines",
          "The equivalence checks apply those two changes before comparing lines" in flat_agents
          and "after those two permitted transformations" in flat_agents
          and "one-level demotion of a level-2 Markdown heading" in flat_agents)
    check("AGENTS.md keeps raw data off the editable-surface list",
          "only a lower surface that is editable changes" in flat_agents
          and "raw data is a read-only source, so the editable manuscript surfaces are the levels below it"
              in flat_agents
          and "only an editable lower surface changes, highest to lowest: code, then raw data"
              not in flat_agents)
    check("AGENTS.md keeps an audit observation off the shared scale",
          "it carries no tier and is not on the shared scale" in flat_agents
          and "may re-derive an observation and file the underlying defect as a finding"
              in flat_agents
          and "file an observation on the shared scale" not in flat_agents)
    check("AGENTS.md conditions the judged bytes on whether bounded repair ran",
          "The panel runs after bounded repair when a bounded repair runs" in flat_agents
          and "When no bounded repair runs, or the plan is empty, the arm’s revised "
              "version is its only candidate" in flat_agents
          and "The pre-repair package is not scored" not in flat_agents)
    check("AGENTS.md applies retention only on a full numeric-key tie",
          "The champion decision applies retention only when the full numeric key ties" in flat_agents
          and "this retention overrides the prefix and the digest" not in flat_agents)
    check("AGENTS.md ranges the review over the ENTIRE round corpus",
          "take the ENTIRE round corpus as their object" in flat_agents
          and "the analysis code when the corpus carries it" in flat_agents
          and "take the ENTIRE submission package as their object" not in flat_agents)
    check("AGENTS.md keeps external citations outside the dangling-path rule",
          "may refer by path only to content the submission itself carries" in flat_agents
          and "A citation of external literature, a public dataset or a DOI is not such a path"
              in flat_agents)
    check("AGENTS.md separates certification from a clean report and names the guided-review gap",
          "Certification is a verdict on the integrity of that decision, not a claim that the "
          "package is clean" in flat_agents
          and "no output calls such a round clean" in flat_agents
          and "A post-repair verification record that leaves an unrepaired defect withholds the repaired candidate"
              in flat_agents)
    check("AGENTS.md counts the subordination statement as profile-only text",
          "the subordination statement the next bullet requires" in flat_agents
          and "this statement is part of the profile-only text named in the preceding bullet"
              in flat_agents)
    # Rule 13: a stage is a self-contained session with one uniform retry
    # contract, and the stages relate by a recorded DAG. The three statements
    # are pinned because each one was, or nearly became, a silent gap: the
    # revision audit and the judge were retried BLIND (no previous-failure
    # block) while every other stage was not, and the chain's dependency
    # arrows are the only place the stage order is stated in prose.
    check("AGENTS.md states the uniform three-attempt retry contract",
          "at most three attempts per stage per invocation" in flat_agents
          and "One retry contract for every stage" in flat_agents)
    check("AGENTS.md requires every retry to carry the previous attempt's failure",
          "Every retry carries the previous attempt's failure" in flat_agents
          and "PREVIOUS_ATTEMPT_ERRORS.md" in flat_agents
          and "is not wired" in flat_agents)
    check("AGENTS.md makes every stage self-contained and records the stage DAG",
          "Every stage is a complete session by itself" in flat_agents
          and "**The DAG.**" in flat_agents
          and "deps_settled" in flat_agents
          and "no stage rescues another" in flat_agents)
    # Rule 14's list must be the set the CODE protects: adding an evidence area
    # without naming it in AGENTS.md (or renaming `non-revised/`) would leave the
    # policy describing a boundary that no longer matches the filesystem.
    pp = load("layout_pipeline_rules", WS / "paper_refine_pipeline.py")
    check("AGENTS.md lists every read-only directory the code protects",
          "Rule 14." in flat_agents
          and all(name in flat_agents for name in pp.EVIDENCE_DIRNAMES)
          and pp.PRISTINE_DIR in flat_agents
          and "original_submission" in flat_agents)
    check("AGENTS.md forbids the read-only operations by name",
          all(tok in flat_agents for tok in
              ("`rm`", "`rm -rf`", "`mv`", "`echo >`", "`touch`", "`chmod`",
               "`shutil.move`", "`Path.write_text`")))
    check("AGENTS.md documents mode bits, parent permissions and integrity failures",
          "write bit is UNSET" in flat_agents
          and "PermissionError" in flat_agents
          and "permissions on its parent" in flat_agents
          and "reported as failed rather than completed" in flat_agents)
    check("AGENTS.md permits the read-only operations",
          "Anything that only READS is permitted" in flat_agents
          and "copying FROM them" in flat_agents)


def main() -> int:
    test_line_limit()
    test_loaders_and_parts()
    test_removed_compatibility()
    test_champion_select_cli()
    test_fact_preservation_prompts()
    test_operational_contract()
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
        return 1
    print("ALL SOURCE-LAYOUT CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
