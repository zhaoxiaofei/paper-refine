# Diagnostics and recovery

## Diagnostic severity, recovery and `--fail-tier`

This policy governs every warning, error and other diagnostic `paper_pipeline.py` produces. It does
not replace the role, audit, ranking or certification rules above.

### Tiers and codes

Every diagnostic carries one of five ordered tiers — `DEBUG` (0), `INFO` (1), `WARNING` (2), `ERROR`
(3), `CRITICAL` (4) — a stable code and the affected operation, and renders as
`TIER-<NAME>-<CODE>: <message>`. Severity describes impact, never recoverability: every tier has a
recovery routine and none is inherently unrecoverable. The manuscript's recovery actions live in
`paper_pipeline_parts/p26_recovery.py`; the shared taxonomy, record schema, retry helper and
renderers live in `agent-common/agent_common/recovery.py` (also used by `generic-debug-pipeline`),
frozen into every new root under rule 11.

### Failure policy

`--fail-tier` accepts case-insensitive names or integer ranks 0-4 on the executable and every
subcommand, before or after the command name; an invalid value is a usage error (exit 2) and is
never replaced by another threshold. The default is `CRITICAL`, which no diagnostic exceeds, so the
default always continues and every diagnostic follows recovery. The comparison is strict,
`diagnostic_rank > configured_fail_tier_rank`: strictly above the threshold, emit and record the
diagnostic, preserve the available outputs and audit records, print the failure message (code,
severity, threshold, affected operation) and stop with exit 6; at or below it, including equality,
invoke recovery and continue. Evaluation happens when each diagnostic is emitted, including
transient failures; it is never deferred until retries are exhausted and severity is never
downgraded to dodge the policy.

### Recovery coverage

Bounded retries, lenient input decoding, fallback outputs, skipping an affected item, marked partial
results, disabling an optional capability, preserved intermediate work and a documented paused state
are used; each records its attempt limit, fallback, effect on outputs and behaviour after
exhaustion. Exhaustion never terminates an always-continue run: the affected work is marked
incomplete or blocked, completed rounds and pinned outputs are preserved and independent work
continues; when nothing can proceed the run records a blocked or paused state without busy-looping.
Skipped, substituted, omitted or incomplete content is labelled as such, and a skipped integrity
check is never reported as verified. An unexpected exception at the command boundary is recorded as
a CRITICAL diagnostic, then reported; a `die()` refusal is `COMMAND_REFUSED`; a completed command
stopped on a non-certified verdict is `RUN_VERDICT`; `SAFETY_GUARD_TRIPPED` is reserved for an
explicit safety guard.

### Audit destination

Each invocation's recovery records go incrementally to `<resolved --root>/.recovery/recovery.jsonl`,
with `.recovery/run.json` distinguishing an in-progress run from a finalized one; the readable
report is `<resolved --root>/RECOVERY.md`, directly in that root (never in `reports/` or a stage
directory) and its location is printed as `[recovery] report: <path>`. The root is never created
merely to hold a report: a mistyped `--root` stays missing and the report goes to the documented
fallback location, which is printed.

### History

Each run's section is delimited by `<!-- recovery-run:<id> -->` markers, a later run replaces only
its own, and a previous in-progress section becomes `INTERRUPTED`. Each section records the run id,
timestamps, command, configuration, status, a summary, affected outputs, review needs and the
detailed events; a run with no recovery says so and never implies every check ran. Read-only
commands (`status`, `trend`, `agents`, `selfcheck`) write nothing into the root they inspect;
report-writing failures have their own recovery and obey the same failure policy.

### Future changes

Every new diagnostic and every new entry point must choose a tier, a stable code and a recovery
routine from this policy and must honour `--fail-tier`. A new diagnostic-driven
`sys.exit`/`raise SystemExit` outside the shared policy is a bug, and recovery-result reporting must
not recursively emit diagnostics or recover in an unbounded loop.
