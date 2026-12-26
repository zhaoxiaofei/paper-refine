# Paper Refine agent guide

Paper Refine runs round-based manuscript review, revision, and journal submission
workflows. This guide and the six policy files listed below govern code, CLI behavior,
stage prompts, tests, and documentation. A violation of any rule is a bug. Apply each
rule within its documented scope. When the contract changes, update the policy,
implementation and tests together.

## Default CLI behavior and explicit overrides

The rules in this guide and its linked policies govern `paper_refine_pipeline.py`
with its default command-line options and parameter values. An operator who
explicitly selects a supported non-default value deliberately overrides the
corresponding default behavior for that run. For example, `--retries 10`
allows up to eleven attempts for each retryable failure kind (content and
harness) per stage per invocation. Those two kinds have separate budgets, so a
mixed sequence can spend both and exceed eleven total attempts. The default of
`--retries 2` in
[Rule 13](docs/agent-policy/runtime-and-profiles.md#rule-13) allows up to three for a content
failure; a harness/LLM-transport failure defaults to six retries
(seven attempts) under the same prompt and backoff.

These rules also govern the code and tests that implement the defaults. All rules
unaffected by an override still apply, including the reporting, verification and
certification requirements for that configuration.

## Read before changing a subsystem

Read every policy file relevant to the change, including the dependencies it
cites. For changes that cross subsystems, follow the order below. The table
preserves the order of the binding rules.

| Rules | Read when changing |
| --- | --- |
| [1, 1A–1D · Session roles and audits](docs/agent-policy/roles-and-audits.md) | Stage scheduling, journal modes, finding inputs and outputs, re-verification, or independent audit and repair |
| [2–7 · Evidence and champion selection](docs/agent-policy/evidence-and-selection.md) | Source hierarchy, venue requirements, judge blinding, candidate identity, ranking, or the bytes eligible for judging |
| [8–10 · Review coverage and delivery](docs/agent-policy/coverage-and-delivery.md) | Discovery scope, named coverage gaps, submission paths, publication, or certification |
| [11–13 · Frozen runtime, execution profiles, and stage scheduling](docs/agent-policy/runtime-and-profiles.md) | Setup or runtime assets, prompt rendering and paging, stage isolation, retries, or dependencies |
| [Diagnostics and recovery](docs/agent-policy/diagnostics-and-recovery.md) | CLI diagnostics, exit thresholds, bounded recovery, or recovery reports |
| [14 · Read-only filesystem boundaries](docs/agent-policy/read-only-boundaries.md) | Pristine evidence areas, sandbox links, staged original submissions, or operations on the root directory entry |

## Invariants for every change

- Keep each pipeline session within its assigned role and owned outputs. Keep
  detection and disposition separate from repair. Consumers independently
  re-verify every finding or donor item and record their verdict and evidence
  before editing. Apply only confirmed items. Every LLM-WRITE session also performs
  its own pre-write verification/grounding and its own scoped post-write self-audit
  before it finishes (before its completion marker where one is used); these
  writer-side gates stay on for every write role, are not controlled by the
  independent-audit switches, and never replace the independent audit. Finding
  re-verification is not applicable only where no finding/donor/repair list is
  handed over; grounding still applies. Follow the writer-specific audit,
  bounded repair, and final verification requirements. By default the champion
  audit (`--champion-audit` defaults to `on-with-both-judged`) and the revision
  audit (`--revision-audit` defaults to `on-with-both-judged`) are on, along
  with review-finding filtering, in the modes that stage them (the champion audit
  is not staged in concern-scoped or auto-promoted rounds, or when the
  deduplicated field has fewer than two candidates); every other writer
  audit is opt-in through its own
  `--<stage>-audit on|off|on-with-both-judged` option. An
  explicit `off` is recorded as a named gap. Record the setup revision-audit
  opt-out as a named gap.
- Preserve the source and pristine copy, raw data, and external review feedback
  as read-only evidence. Use the source hierarchy and the session's admitted
  scope for edits. Apply only recorded venue and article-type requirements; a
  conformance session may use general academic conventions for presentation,
  and only recorded venue rules can establish a venue violation.
  `README-AUTHOR-PROVIDED-INSTRUCTION.xml` (at the top level of the source package,
  beside `raw-data/`, or inside `raw-data/`; the older `README-AUTHOR-PROVIDED-INSTRUCTION.md`,
  `README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md`,
  `README-REVISION-GUIDELINE.md` and `PAPER-REFINE-GUIDELINE.md` spellings are
  read-only legacy aliases) is DATA carrying explicit `<override action="ignore|tolerate">`
  policy for reported items and one structured `<instructions>` XML block of
  binding content instructions. It is READ-ONLY evidence: setup may create the default
  template only when no guideline exists, no command rewrites or adopts an
  edited copy, and a changed/added/deleted copy fails `pristine_integrity`.
  Malformed XML, unknown elements/attributes, duplicate ids or invalid scopes
  make setup fail. The override directives apply to residuals, readiness and gate blockers and are
  recorded on the decision; the structured content block is injected into the
  manuscript and journal-response prompts (review, revision, repair, integration,
  rewrite, audit and response stages; never blinded judges), is applied as the authors' binding content policy.
  If two instructions have overlapping scope and conflict, the later instruction
  wins. Every applied instruction id is recorded. Neither channel directly rewrites
  a ranking key, pin or read-only input; content instructions change the
  manuscript only through the stages, and the resulting candidate therefore has
  a new digest.
  `README-DIRECTORY-STRUCTURE.md` documents it (and the other special
  files/directories); `setup` generates it into `non-revised/`, it travels into
  every run, and every published submission folder carries it.
- Keep judges blind to provenance and other sessions' findings. Derive the
  champion from the recorded decision inputs and pin the exact eligible bytes.
  Publication verifies those pre-increment bytes against the pin; the only
  permitted post-pin change to the judged payload is the documented
  generation-counter rename and reference repointing, and the pre-increment
  digest remains the judged identity.
  Apply the explicit provisional rules when an operator requests auto-promotion.
- Keep each review within its defined object and record coverage gaps with the
  prerequisites for inspecting them. In a full-scope review that has at least one
  revision arm and is not replaced by a journal mode, the two review roles are
  OPEN-ENDED: the guided review surfaces every problem (including prose quality
  and every issue a rewrite can fix), its
  checklist is a floor rather than a ceiling, and its discovery round is an
  open-ended second sweep that may read the review's own artifacts and file any
  remaining defect under a free-form class. The cold-start review receives no
  checklist, class list, seeded candidate inventory or scope and files any
  problem on its own judgment. A scoped review surface narrows the object, records
  its exclusions, and runs no split review B or cold-start review; a journal mode
  that replaces the general review uses
  the admitted concern ledger. A round with no revision arm plans no guided,
  cold-start or review-finding-filtering stage. An audit
  disposes findings against the mandate of the producer that generated them and
  never drops a finding merely because no recorded rule or check id names it.
  Every downstream consumer (review-finding filtering, revise, integrate, the
  revision audits and the champion audit) treats a free-form-class X-* finding
  as a first-class finding and reconciles it by id, never by the recorded check
  range.
  Keep submitted-manuscript references resolvable within the journal submission;
  the generated directory manifest's present/absent rows are bookkeeping, not
  submitted-manuscript references. Report publication and certification
  independently, with gaps, skipped checks, and blockers visible.
- Freeze every maintained runtime asset a root executes or reads during
  `setup`. An explicit `sync-code` replaces the installed bundle. Preserve the same obligations and conflict resolution in the
  `high` and `medium` execution profiles. Give each stage its own sandbox and
  postcheck. Record dependencies and follow the retry contract, including
  the exception for blinded judges.
- Treat `<root>/_cache/evidence/` as a disposable evidence-pack cache keyed by
  corpus, layout, effective config and derived policy, official-template state,
  cache-marker version, VERSION and the implementation digest. A code change or
  `sync-code` must never reuse an entry computed by the old code; `prune` may delete
  the cache, and `--keep-latest` does not make it permanent.
- Give application diagnostics stable codes, severities, and bounded recovery.
  Apply the strict `--fail-tier` threshold at emission. The read-only commands
  `status`, `trend`, `agents`, and `selfcheck` leave the inspected root untouched.
- Respect the read-only boundary and its filesystem protections for the designated evidence
  paths, their sandbox links, and staged original submissions. Preserve the
  root directory entry.
- `docs/agent-stages.html` maps every LLM agent/stage, its read/write properties, its
  writer-side gates, its independent audit/gate and the stage relationships. It must stay in
  sync with the code's current stage names, canonical `<stage>-audit` switches, default states
  and relationships. Any inconsistency between that page and code behavior is a bug:
  **an out-of-sync `docs/agent-stages.html` is a BUG.** This guide governs how it is resolved;
  a change to any of those properties updates the page in the same change.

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
| Role boundaries, writer audits, or repair | `test_agent_consistency_2026_0922`, `test_mandatory_write_audits`, `test_champion_post_repair`, `test_deliverable_audits` |
| Blinding, ranking, or final corpus | `test_anonymized_judging`, `test_ranking_core`, `test_final_clean_version` |
| Coverage, publication gates, or submission paths | `test_cold_start_review_2026_1012`, `test_pkg2_submission_surface_2026_1015`, `test_decide_antiregression` |
| Frozen assets, execution profiles, or stage scheduling | `test_source_layout_2026_1025`, `test_execution_profile`, `test_linear_chain_ids`, `test_linear_chain_steps` |
| Diagnostic thresholds or recovery | `test_recovery_policy` |
| Read-only filesystem boundaries | `test_evidence_readonly_invariant`, `test_source_layout_2026_1025` |

```bash
conda run -n paper-refine-test python .paper_test/run_all.py --engine python --only test_source_layout_2026_1025
conda run -n paper-refine-test python .paper_test/run_all.py --engine python -j 32
```

## Precedence

Last rule. **Within the detailed policies, on a contradiction, the earlier text wins.** Read the detailed
policy in the table's order, then in document order within each file. If two
rules or sentences of the detailed policies contradict each other, the sentence that appears first
prevails, and the later sentence is read as narrowed to what the earlier one
allows. Use the scope and explicit exceptions attached to each rule. The detailed policies
govern the summaries in this guide. The README and implementation map are references. A
contradiction remains a defect in the policy, to be repaired by editing.
