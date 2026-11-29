# Paper Refine agent guide

Paper Refine runs round-based manuscript review, revision, and journal submission
workflows. This guide and the linked policy files are binding on code, commands,
stage prompts, tests, documentation, and operator-facing behavior. A violation
of any rule is a bug. Amend the relevant policy before introducing an exception.

## Read before changing a subsystem

Read every policy file relevant to the change, including the dependencies it
cites. For changes that cross subsystems, follow the order below. The table
preserves the order of the binding rules.

| Rules | Read when changing |
| --- | --- |
| [1, 1A–1C · Session roles and audits](docs/agent-policy/roles-and-audits.md) | Stage scheduling, journal modes, finding inputs and outputs, re-verification, or independent audit and repair |
| [2–7 · Evidence and champion selection](docs/agent-policy/evidence-and-selection.md) | Source hierarchy, venue requirements, judge blinding, candidate identity, ranking, or the bytes eligible for judging |
| [8–10 · Review coverage and delivery](docs/agent-policy/coverage-and-delivery.md) | Discovery scope, named coverage gaps, submission paths, publication, or certification |
| [11–12 · Frozen runtime and execution profiles](docs/agent-policy/runtime-and-profiles.md) | Setup or runtime assets, stage prompt rendering, paging, or profile equivalence |
| [Diagnostics and recovery](docs/agent-policy/diagnostics-and-recovery.md) | CLI diagnostics, exit thresholds, bounded recovery, or recovery reports |

## Invariants for every change

- Keep each pipeline session within its assigned role and owned outputs. Keep
  detection and disposition separate from repair. Consumers independently
  re-verify every finding or donor item and record their verdict and evidence
  before editing. Apply only confirmed items. Follow the writer-specific audit,
  bounded repair, and final verification requirements.
- Preserve the source and pristine copy, raw data, and external review feedback
  as read-only evidence. Use the source hierarchy and the session's admitted
  scope for edits. Apply only recorded venue and article-type requirements.
- Keep judges blind to provenance and other sessions' findings. Derive the
  champion from the recorded decision inputs and pin and publish the exact
  eligible bytes. Apply the explicit provisional rules when an operator requests
  auto-promotion.
- Keep each review within its defined object and record coverage gaps with the
  prerequisites for inspecting them. Keep submitted paths resolvable within the
  journal submission. Report publication and certification independently, with
  gaps, skipped checks, and blockers visible.
- Freeze every maintained runtime asset a root executes or reads during
  `setup`. Preserve the same obligations and conflict resolution in the
  `high` and `medium` execution profiles.
- Give application diagnostics stable codes, severities, and bounded recovery.
  Apply the strict `--fail-tier` threshold at emission. The read-only commands
  `status`, `trend`, `agents`, and `selfcheck` leave the inspected root untouched.

## Setup and verification

Initialize the required submodule and create the documented offline test environment
from the repository root.

```bash
git submodule update --init --recursive
bash scripts/create-test-env.sh
```

Run the suites that exercise the changed behavior. The [test guide](README.md#tests)
covers the full suite and the fallback for a read-only Conda environment. The
[implementation map](paper_pipeline_parts/README.md) locates the relevant modules.

| Change | Start with these suites in `.paper_test/` |
| --- | --- |
| Role boundaries, writer audits, or repair | `test_agent_consistency_2026_0922`, `test_mandatory_write_audits`, `test_deliverable_audits` |
| Blinding, ranking, or final corpus | `test_anonymized_judging`, `test_ranking_core`, `test_final_clean_version` |
| Coverage, publication gates, or submission paths | `test_cold_start_review_2026_1012`, `test_pkg2_submission_surface_2026_1015`, `test_decide_antiregression` |
| Frozen assets or execution profiles | `test_source_layout_2026_1025`, `test_execution_profile` |
| Diagnostic thresholds or recovery | `test_recovery_policy` |

```bash
conda run -n paper-refine-test python .paper_test/run_all.py --engine python --only test_source_layout_2026_1025
conda run -n paper-refine-test python .paper_test/run_all.py --engine python -j 32
```

## Precedence

Last rule. **On a contradiction, the earlier text wins.** Read the detailed
policy in the table's order, then in document order within each file. If two
rules or sentences contradict each other, the sentence that appears first
prevails, and the later sentence is read as narrowed to what the earlier one
allows. The detailed policy governs the summaries in this guide. A
contradiction remains a defect in the policy, to be repaired by editing.
