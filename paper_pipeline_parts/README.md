# `paper_pipeline_parts/` — the orchestrator's implementation

`paper_refine_pipeline.py` is a thin loader. It executes the ordered `pNN_*.py` parts
**in filename order** in its own module globals, so the split is a pure
concatenation at runtime: imports, constants, forward references and
monkeypatching behave exactly as they did in the single-file source. Every part
it executes is a real Python file (each carries
`from __future__ import annotations`) and every file is at most 10,000 lines.

| part | responsibility |
|---|---|
| `p00_prelude.py` | imports, version, defaults, round schedule, run-log primitives |
| `p01_venues.py` | venue profiles, templates, exemplars, input-area names |
| `p02_journal_modes.py` | revision modes, round counts/IDs, length/caption policy, the classified manual-TODO table and its CSV |
| `p03_prompts.py` | the embedded master prompt, stage prompt builders, shared prompt blocks, and the writer-side pre-write verification/grounding and post-write self-audit gates (rule 1D) |
| `p04_utils.py` | hashing, atomic JSON/CSV/text writers, state helpers, hashes, permissions (the `--only` grammar lives in p18) |
| `p05_state_corpus.py` | `Ctx`, integrity, version corpora, judge views, sandbox materialization |
| `p06_postchecks.py` | completion signals, postchecks, discovery contract, raw-data/artifact checks, opaque-identifier evidence gates |
| `p07_stage_quality_journal.py` | language/integration quality, journal stages, self-check, the integration `revalidated`/Rule 1B ledger gate |
| `p08_selection_driver.py` | aggregation, champion selection, pin/winner publication, round driver, and the report-only audit pair panels |
| `p09_setup.py` | `setup`/`set-*`, `run`, `run-decide`, `conform`, `build-venue-templates`, `add-venue`, `adopt-sweep` |
| `p10_reports.py` | raw-score, issue-census and defect-list writers, review archives, and decision gap summaries |
| `p11_defect_triage.py` | the diagnostic LLM defect triage |
| `p12_conflicts_decide.py` | package-hygiene scans, PKG-2 repair, decision report, `decide`, `status` |
| `p13_redlines.py` | tracked-changes generation |
| `p14_tracking.py` | difference-tracking copies and persistent renders |
| `p15_pdf.py` | PDF rendering |
| `p16_retry.py` | `retry`, and `prune` (sandboxes, attempt archives and the disposable evidence cache) |
| `p17_cli.py` | argument parser, command dispatch, and the `trend` and `agents` reporting views |
| `p18_helpers.py` | the `--only`/`--runs` ROUND/STAGE/SESSION selection grammar (`OnlySpec` and its parsers), shared bounded-subprocess/aux-root/text helpers, the lenient JSON recovery (`_json_from_text`), and the per-root `<root>/_cache/evidence/` pack cache (corpus/config/version/implementation keyed, whitelisted members, lookup-TTL aware) -- split out to keep `p04_utils.py` under 10,000 lines |
| `p19_profiles.py` | the EXECUTION PROFILE (`high` / `medium`: `medium` pages the elaborative rule blocks out of every stage prompt into `INSTRUCTIONS/PROFILE_RULES.md`) and the GUIDED-REVIEW switch (`--no-guided-review`: the cold-start review alone, with the guided classes recorded as a named gap) |
| `p20_judge_conflicts.py` | the cross-judge conflict audit (split from `p12` to keep every part under 10,000 lines) |
| `p21_removal_accounting.py` | removal accounting: soft-deletion unit filter, finding-removal ledger gate, the revision-ledger final-status reader, and the outline/disposition-artifact gate (split from `p06`/`p07` to keep every part under 10,000 lines) |
| `p22_resume_continuation.py` | session continuation: CLI session-id capture, resume argv, the continuation gate and the continuation prompt, plus the audit coverage/disposition gates (split from `p06`/`p07` to keep every part under 10,000 lines) |
| `p23_postchecks_mcp.py` | the MCP stdio JSON-RPC client, the docx converter/comparer wrappers and the orchestrator's visual render chain (split from `p06` to keep every part under 10,000 lines) |
| `p24_deliverable_audits.py` | the independent audit + one-pass repair of the two LLM journal deliverables that had no second reader: the generated concern ledger / `JF` finding list, and the response-to-reviewers letter + `response_map.json`; also the revision audit's concern-scoped prompt block |
| `p25_write_quality.py` | independent audits, bounded repairs and exact-byte acceptance for write-stage authors (config-fill, add-venue, template/conform, response, response-draft, feedback, rewrite, integrate, champion); audits are opt-in except the default-on champion audit, revision audit and review-finding filtering; pre-repair snapshots for the pair panels; final revision verification |
| `p26_recovery.py` | shared five-tier diagnostic severity, recovery records and `--fail-tier`; writes `<resolved --root>/RECOVERY.md` and the incremental `.recovery/` journal (engine: `agent-common/agent_common/recovery.py`) |
| `p27_late_checks.py` | sandbox self-check implementation and PKG-1 internal-artifact checks |
| `p28_guideline.py` | `README-AUTHOR-PROVIDED-INSTRUCTION.xml` (source root or `raw-data/`; legacy `.md` and `PAPER-REFINE-GUIDELINE.md` aliases) XML author policy, gate overrides (`ignore:`/`tolerate:`), content instructions, the readiness gate and the final-clean open-item helpers (split out to keep `p04`/`p12` under 10,000 lines) |
| `p29_overflow_helpers.py` | overflow helpers split out of `p04`/`p06`/`p07`/`p12` to keep every part under 10,000 lines: template-placeholder detection, the run-audit note cells, the repair/regression and duplicate-document role gates and the other small shared renderers |
| `p30_document_roles.py` | the run's DECLARED document roles (`pipeline_config.json["documents"]`): which file is the main manuscript, the cover letter, the supplement and which are attachments. A declared role outranks the file-name heuristics (the guess that dropped a `…Feedback…` manuscript from every written-surface scan) but never the read-only evidence areas; a broken map installs nothing and refuses `run`/`decide` |
| `p31_champion_audit.py` | champion audit -> bounded repair -> blinded pre/post-repair champion judge comparison; the shared pre/post pair-judge materializer used by the report-only rewrite/integrate/conform panels; registers the repaired champion (`cr`) and the canonical `review_finding_filtering` aliases |
| `p32_extension_helpers.py` | extension helper blocks split out to keep every part under 10,000 lines: judge-view reference rewriting, declared-role publication remapping, `write_quality_ctx`, package display/identity helpers and stale-terminal champion reset |

`ranking.py` and `decision_report.py` are **not** executed parts: the loader
imports them on demand with `_load_pipeline_module` (`p02_journal_modes.py`
loads `ranking.py`; `p12_conflicts_decide.py` loads `decision_report.py`), so
they never run in the loader's globals and need no
`from __future__ import annotations`. They are listed separately here because
`setup`/`sync-code` freeze the whole directory.

| import-on-demand module | responsibility |
|---|---|
| `ranking.py` | pure ranking and defect census from the recorded round inputs |
| `decision_report.py` | Markdown heading and integrity summary from prepared decision data |
| `bookkeeping_names.py` | the ONE bookkeeping-name regex shared by the pipeline and both skills (imported on demand by `p02_journal_modes.py`) |

**Packaging:** `setup` and `sync-code` copy this directory together with the
loader. A root without it cannot start, and `pipeline_identity()` records the
directory digest in the module manifest so a partial/stale bundle is reported.
