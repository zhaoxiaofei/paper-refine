# Paper Refine agent guide

Paper Refine runs round-based manuscript review, revision, and journal submission
workflows. This guide and the six policy files listed below govern code, CLI behavior,
stage prompts, tests, and documentation. A violation of any rule is a bug. Apply each
rule within its documented scope. When the contract changes, update the policy,
implementation and tests together.

## Default CLI behavior and explicit overrides

These rules govern `paper_refine_pipeline.py` defaults. An explicit supported non-default
value overrides that default for the run; unaffected rules still apply, including reporting,
verification and certification. Content and harness retry budgets are separate; Rule 13
defines their defaults.

## Read before changing a subsystem

Read every relevant policy file, including dependencies it cites. For cross-subsystem
changes, follow this order, which is also the rule precedence.

| Rules | Read when changing |
| --- | --- |
| [1, 1A–1D · Session roles and audits](docs/agent-policy/roles-and-audits.md) | Stage scheduling, journal modes, finding inputs and outputs, re-verification, independent audit and repair |
| [2–7 · Evidence and champion selection](docs/agent-policy/evidence-and-selection.md) | Source hierarchy, venue requirements, judge blinding, candidate identity, ranking, judged bytes |
| [8–10 · Review coverage and delivery](docs/agent-policy/coverage-and-delivery.md) | Discovery scope, coverage gaps, submission paths, publication, certification |
| [11–13 · Frozen runtime, execution profiles, and stage scheduling](docs/agent-policy/runtime-and-profiles.md) | Runtime assets, prompt rendering and paging, stage isolation, retries, dependencies |
| [Diagnostics and recovery](docs/agent-policy/diagnostics-and-recovery.md) | CLI diagnostics, exit thresholds, bounded recovery, recovery reports |
| [14 · Read-only filesystem boundaries](docs/agent-policy/read-only-boundaries.md) | Pristine evidence, sandbox links, staged original submissions, root entry |

## Invariants for every change

- Keep every session within its role and owned outputs. Detection and disposition stay separate from
  repair. Consumers re-verify findings/donor items, record verdict and evidence, and apply only
  confirmed items. Every LLM-WRITE session also performs its own pre-write verification/grounding
  and scoped post-write self-audit before it finishes (before its completion marker where used);
  these writer-side gates stay on for every write role, are not controlled by independent audit
  switches, and never replace independent audit. `LLM-WRITE` means an LLM session that owns and may
  change a target deliverable or owned target record (authoring or repair); finding-consuming
  writers are a subset. `READ-ONLY` sessions generate findings, scores, verdicts, audit/repair
  plans or reports without editing the target. `DISPOSITION` sessions consume an existing finding or
  concern inventory, write only dispositions, coverage rows or observations, and neither generate
  findings nor edit the target. Every session has exactly one of these three authority classes; the
  class is not another role, and a multi-session chain may contain sessions of different classes.
  No-list `LLM-WRITE` sessions still ground. Defaults:
  `--champion-audit` defaults to `on-with-both-judged`; `--revision-audit` defaults to
  `on-with-both-judged`; review-finding filtering (a `DISPOSITION` stage) is on where staged.
  Every other configurable audit uses `--<stage>-audit on|off|on-with-both-judged`; values are
  case-sensitive, uppercase `ON`/`OFF`/`ON-WITH-BOTH-JUDGED` override lowercase conflicts, and
  explicit off is a named gap. Record the setup revision-audit opt-out as a named gap. Champion
  audit is not staged in concern-scoped or auto-promoted rounds, or with fewer than two
  candidates. The post-publication change-history summary is on by default for
  `decide`/`run-decide`; `--no-change-history` disables it. Its report is a sibling of the
  published corpus, outside the submission folder.
- Keep state-revealing bookkeeping outside the submission folder: change history is a sibling of
  the published corpus, and `setup` moves other bookkeeping artifacts (author-to-complete/
  author-todo, reports, ledgers, completion signals and the embedded venue record) out of
  `non-revised/` into `<root>/reports/source-excluded/`. The read-only instruction families and
  the generated directory manifest stay in `non-revised/`.
- Preserve source, pristine copy, raw data and external feedback as read-only evidence. Use the
  hierarchy and admitted scope; apply only recorded venue/article-type requirements. Only recorded
  venue rules establish a venue violation; conformance may use academic conventions for
  presentation. `README-AUTHOR-PROVIDED-INSTRUCTION.xml` is read-only DATA carrying item overrides
  and zero or one `<instructions>` content-policy block, injected into review, revision, repair,
  integration, rewrite, audit, disposition and journal-response prompts, never blinded judges.
  Its setting elements and override/instructions blocks are optional; omitted settings fall through
  to the next resolution level (auto-infer), while omitted overrides/instructions apply nothing.
  Setup creates its default only when no guideline exists; no command rewrites an existing file or
  adopts an edited
  copy, and change/addition/deletion fails `pristine_integrity`. Legacy aliases are
  `README-AUTHOR-PROVIDED-INSTRUCTION.md`, `README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md`,
  `README-REVISION-GUIDELINE.md` and `PAPER-REFINE-GUIDELINE.md`. Overlapping instructions that
  conflict use the later one; applied ids are recorded. Content policy changes manuscripts only
  through stages, not a ranking key, pin or read-only input. `README-DIRECTORY-STRUCTURE.md` is the
  generated read-only manifest, carried into every run and published submission folder.
- Keep judges blind to provenance and other sessions' findings. Derive the champion from recorded
  inputs and pin the exact eligible bytes; publication verifies pre-increment bytes against the pin,
  with only the documented generation-counter rename and reference repointing after it, plus
  compiling a PDF missing from the pin for an editable source the final package carries. The
  pre-increment digest remains judged identity. Auto-promotion is provisional, never a judged
  result.
- Keep reviews within their objects, record coverage gaps with prerequisites, and reconcile X-* by
  id. Full-scope review with a revision arm is OPEN-ENDED (checklist is a floor; discovery is a
  second sweep); cold-start has no checklist, class list or scope; scoped reviews record exclusions;
  journal modes use the admitted concern ledger; no revision arm plans no review. Submitted-
  manuscript references must resolve within the submission; manifest rows are bookkeeping. Report
  publication and certification independently, with gaps, skipped checks and blockers visible.
- Freeze maintained runtime assets in `setup`; only `sync-code` replaces the bundle. Keep `high` and
  `medium` profiles equivalent, give each stage a sandbox/postcheck, record dependencies and follow
  the retry contract, including the blinded-judge exception.
- Treat `<root>/_cache/evidence/` as a disposable evidence cache keyed by corpus, layout, effective
  config and derived policy, official-template state, cache-marker version, VERSION and the
  implementation digest. A code change or `sync-code` must not reuse an old-code entry; `prune` may
  delete it.
- Use stable diagnostic codes, severities and bounded recovery. Apply `--fail-tier` at emission.
  `status`, `trend`, `agents`, and `selfcheck` leave the inspected root untouched.
- Respect read-only boundaries for evidence paths, sandbox links and staged original submissions.
  Preserve the root directory entry.
- Wrap Markdown prose at 100 characters using automatic wrapping. Do not force a break in a
  non-wrappable construct: tables, fenced code, headings, URLs/hyperlinks, inline code, or any
  line whose break would change the rendered output.
- Keep stage names, authority classes, audit switches, defaults and relations consistent with
  current code behavior in `docs/agent-stages.html` and the policy documentation.
  Any inconsistency between that page and code behavior is a bug; changes update it.

## Setup and verification

Initialize the submodule and create the offline test environment:

```bash
git submodule update --init --recursive
bash scripts/create-test-env.sh
```

Run suites for changed behavior.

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

Last rule. **Within the detailed policies, on a contradiction, the earlier text wins.**
Read the detailed policy in the table's order, then document order within each file. If
two rules or sentences contradict, the one appearing first prevails and the later one
is read as narrowed to what the earlier allows. Use each rule's scope and explicit
exceptions. The detailed policies govern this guide's summaries. A contradiction remains a policy
defect to repair.
